"""A pretend Zerodha for tests. Nothing leaves this PC."""
import json
import struct
import urllib.parse

from algotrade.broker.kite_client import KiteError

CE = ("NFO", "NIFTY26DEC25000CE", 111)
EXPIRING = ("NFO", "NIFTY26D0824500PE", 112)     # expires 8 December 2026
INDEX_TOKEN = 256265


CE_NAME = "29 Dec 2026 NIFTY 25000 CE"          # how CE[1] and EXPIRING[1] are shown
EXPIRING_NAME = "8 Dec 2026 NIFTY 24500 PE"


def position(quantity, price=190.0, entry=182.0, exchange="NFO", symbol=CE[1], token=CE[2], product="NRML",
             pnl=None):
    """As Zerodha lists it. pnl is its P&L for the line, including anything already closed."""
    if pnl is None:
        pnl = round((price - entry) * quantity, 2)
    return {"exchange": exchange, "tradingsymbol": symbol, "instrument_token": token, "product": product,
            "quantity": quantity, "average_price": entry, "last_price": price, "multiplier": 1, "pnl": pnl}


def trade(trade_id, side, quantity, price):
    return {"trade_id": trade_id, "exchange": "NFO", "tradingsymbol": CE[1], "product": "NRML",
            "transaction_type": side, "quantity": quantity, "average_price": price}


HEADER = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,"
          "tick_size,lot_size,instrument_type,segment,exchange\n")
FILES = {
    "/instruments/NFO": HEADER + "111,1,NIFTY26DEC25000CE,NIFTY,0,2026-12-29,25000,0.05,65,CE,NFO-OPT,NFO\n"
                                 "112,4,NIFTY26D0824500PE,NIFTY,0,2026-12-08,24500,0.05,65,PE,NFO-OPT,NFO\n",
    "/instruments/BFO": HEADER,
    "/instruments/NSE": HEADER + f"{INDEX_TOKEN},2,NIFTY 50,NIFTY 50,0,,0,0,0,EQ,INDICES,NSE\n"
                             "999,3,NIFTY METAL,NIFTY METAL,0,,0,0,0,EQ,INDICES,NSE\n",
    "/instruments/BSE": HEADER + "265,5,SENSEX,SENSEX,0,,0,0,0,EQ,INDICES,BSE\n",
}


class FakeKite:
    """Stands in for the network under KiteClient."""

    def __init__(self):
        self.positions = [position(-65)]
        self.holdings = [{"exchange": "NSE", "tradingsymbol": "INFY", "instrument_token": 222,
                          "quantity": 10, "t1_quantity": 0, "average_price": 1500.0, "last_price": 1550.0}]
        self.trades = []
        self.price = 190.0
        self.expired = False
        self.user_id = "AB1234"
        self.calls = []
        # ----- the order desk -----
        self.orders, self.gtts, self.placed, self.cancelled = [], [], [], []
        self.behaviour = "fill"          # fill, open, partial, reject, refuse, no_reply, lost, hidden
        self.on_place = None             # a test can act at the moment an order arrives
        self.fail_paths = set()          # requests starting with these answer "500"
        self.freeze = 1000               # largest plain order; "autoslice" is only accepted from here up
        self.refused = []                # orders Zerodha refused before they became orders
        self.partial = 0                 # how much of an order the "partial" behaviour fills
        self.position_lag = False        # positions are only updated by sync()
        self.hidden_reads = 2            # "hidden": the order shows in the book after this many reads
        self.next_id = 1000
        self.trade_no = 0
        self._shown = []                 # position list as the lagging endpoint shows it

    # ----- helpers for tests -----

    def order(self, order_id):
        return next(o for o in self.orders if o["order_id"] == str(order_id))

    def fill(self, order_id, quantity=None):
        """The exchange fills an open order (all of it unless a quantity is given)."""
        order = self.order(order_id)
        take = min(quantity or order["pending_quantity"], order["pending_quantity"])
        self._trade(order, take)
        order["filled_quantity"] += take
        order["pending_quantity"] -= take
        order["status"] = "COMPLETE" if not order["pending_quantity"] else "OPEN"

    def _trade(self, order, quantity):
        sign = 1 if order["transaction_type"] == "BUY" else -1
        for line in self.positions:
            if (line["exchange"], line["tradingsymbol"], line["product"]) == (
                    order["exchange"], order["tradingsymbol"], order["product"]):
                line["quantity"] += sign * quantity
        self.trade_no += 1
        self.trades.append({"trade_id": f"T{self.trade_no}", "exchange": order["exchange"],
                            "tradingsymbol": order["tradingsymbol"], "product": order["product"],
                            "transaction_type": order["transaction_type"], "quantity": quantity,
                            "average_price": self.price})
        order["average_price"] = self.price

    def sync(self):
        """A lagging positions endpoint catches up."""
        self._shown = json.loads(json.dumps(self.positions))

    def add_order(self, symbol=CE[1], side="BUY", quantity=65, status="OPEN", product="NRML",
                  order_type="LIMIT", variety="regular", tag=None):
        """An order that is already there, for example one you placed on Zerodha yourself."""
        self.next_id += 1
        order = {"order_id": str(self.next_id), "status": status, "exchange": "NFO",
                 "tradingsymbol": symbol, "transaction_type": side, "order_type": order_type,
                 "product": product, "quantity": quantity, "filled_quantity": 0,
                 "pending_quantity": quantity, "cancelled_quantity": 0, "average_price": 0,
                 "variety": variety, "tag": tag, "status_message": None, "parent_order_id": None}
        self.orders.append(order)
        return order

    def add_gtt(self, symbol=CE[1], product="NRML", status="active"):
        self.next_id += 1
        self.gtts.append({"id": self.next_id, "status": status, "type": "single",
                          "condition": {"exchange": "NFO", "tradingsymbol": symbol, "trigger_values": [100]},
                          "orders": [{"exchange": "NFO", "tradingsymbol": symbol, "product": product,
                                      "transaction_type": "BUY", "quantity": 65}]})
        return self.gtts[-1]

    def _place(self, form):
        if self.behaviour == "lost":                         # never reached Zerodha, no answer
            raise KiteError("Zerodha not reachable (TimeoutError)")
        quantity = int(form["quantity"])
        if form.get("autoslice") == "true" and quantity < self.freeze:
            self.refused.append(dict(form))
            return 400, {"status": "error", "error_type": "InputException",
                         "message": f"Quantity should be greater than or equal to {self.freeze} for order slicing."}
        if form.get("autoslice") != "true" and quantity > self.freeze:
            self.refused.append(dict(form))
            return 400, {"status": "error", "error_type": "InputException",
                         "message": f"Quantity exceeds the freeze limit of {self.freeze}. Use order slicing."}
        self.placed.append(dict(form))
        if self.on_place:
            self.on_place()
        if self.behaviour == "refuse":
            return 400, {"status": "error", "message": "Insufficient funds", "error_type": "MarginException"}
        order = self.add_order(form["tradingsymbol"], form["transaction_type"], int(form["quantity"]),
                               "OPEN", form["product"], "MARKET", tag=form.get("tag"))
        order["_visible_after"] = self.hidden_reads if self.behaviour == "hidden" else 0
        if self.behaviour == "reject":
            order.update(status="REJECTED", pending_quantity=0, status_message="Margin shortfall")
        elif self.behaviour == "fill":
            self.fill(order["order_id"])
        elif self.behaviour == "partial":
            self.fill(order["order_id"], self.partial)
        if self.behaviour == "no_reply":                      # it was placed and filled, the answer is lost
            self.fill(order["order_id"])
            raise KiteError("Zerodha not reachable (TimeoutError)")
        return 200, {"status": "success", "data": {"order_id": order["order_id"]}}

    def _cancel(self, order_id):
        found = [o for o in self.orders if o["order_id"] == order_id]
        if not found:
            return 400, {"status": "error", "message": "Order not found", "error_type": "InputException"}
        order = found[0]
        if order["status"] in ("COMPLETE", "CANCELLED", "REJECTED"):
            return 400, {"status": "error", "message": f"Order cannot be cancelled: {order['status']}",
                         "error_type": "OrderException"}
        order.update(status="CANCELLED", cancelled_quantity=order["pending_quantity"], pending_quantity=0)
        self.cancelled.append(order_id)
        return 200, {"status": "success", "data": {"order_id": order_id}}

    def __call__(self, method, url, headers, body):
        path = url.split("api.kite.trade", 1)[1]
        self.calls.append((method, path.split("?")[0]))
        bare = path.split("?")[0]
        if any(bare.startswith(prefix) for prefix in self.fail_paths):
            return 500, json.dumps({"status": "error", "message": "Server error",
                                    "error_type": "GeneralException"}).encode()
        if not self.expired and bare.startswith(("/orders", "/gtt")):
            code, data = self._desk(method, bare, body)
            return code, json.dumps(data).encode()
        if self.expired:
            return 403, json.dumps({"status": "error", "message": "Token is invalid",
                                    "error_type": "TokenException"}).encode()
        if path.startswith("/instruments/"):
            return 200, FILES[path].encode()
        if path == "/session/token":
            data = {"user_id": self.user_id, "access_token": "fresh-token"}
        elif path == "/portfolio/positions":
            if self.position_lag and not self._shown:
                self.sync()
            data = {"net": self._shown if self.position_lag else self.positions, "day": []}
        elif path == "/portfolio/holdings":
            data = self.holdings
        elif path == "/trades":
            data = self.trades
        elif path.startswith("/quote"):
            data = {name: {"last_price": self.price, "timestamp": "2026-12-03 11:00:00",
                           "ohlc": {"open": 1, "high": 2, "low": 1, "close": 1},
                           "depth": {"buy": [{"price": self.price - 0.1}], "sell": [{"price": self.price + 0.1}]}}
                    for name in ("NFO:NIFTY26DEC25000CE", "NSE:INFY", "NSE:NIFTY 50", "BSE:SENSEX")}
        else:
            return 404, b'{"status":"error","message":"no","error_type":"InputException"}'
        return 200, json.dumps({"status": "success", "data": data}).encode()


def _desk(self, method, path, body):
    form = dict(urllib.parse.parse_qsl(body.decode())) if body else {}
    if method == "POST" and path == "/orders/regular":
        return self._place(form)
    if method == "DELETE" and path.startswith("/orders/"):
        return self._cancel(path.rsplit("/", 1)[1])
    if method == "GET" and path == "/orders":
        shown = []
        for order in self.orders:
            if order.get("_visible_after", 0) > 0:
                order["_visible_after"] -= 1
                continue
            shown.append({k: v for k, v in order.items() if not k.startswith("_")})
        return 200, {"status": "success", "data": shown}
    if method == "GET" and path == "/gtt/triggers":
        return 200, {"status": "success", "data": self.gtts}
    if method == "DELETE" and path.startswith("/gtt/triggers/"):
        number = int(path.rsplit("/", 1)[1])
        for gtt in self.gtts:
            if gtt["id"] == number and gtt["status"] == "active":
                gtt["status"] = "deleted"
                return 200, {"status": "success", "data": {"trigger_id": number}}
        return 400, {"status": "error", "message": "No such trigger", "error_type": "InputException"}
    return 404, {"status": "error", "message": "no", "error_type": "InputException"}


FakeKite._desk = _desk


class SilentFeed:
    """A live feed that does nothing unless a test pushes ticks."""

    def __init__(self, *args, **kwargs):
        self.tokens = set()
        self.reconnects = []

    def start(self):
        pass

    def subscribe(self, tokens):
        self.tokens |= set(tokens)

    def reconnect(self, reason):
        self.reconnects.append(reason)

    def stop(self):
        pass


def full_packet(token, last, bid, ask, ts):
    values = [0] * 46
    values[0], values[1], values[15] = token, int(round(last * 100)), ts
    packet = struct.pack(">16i", *values[:16])
    for level in range(10):
        price = bid if level < 5 else ask
        packet += struct.pack(">iihh", 100, int(round(price * 100)), 1, 0)
    return packet


def frame(*packets):
    return struct.pack(">h", len(packets)) + b"".join(struct.pack(">h", len(p)) + p for p in packets)
