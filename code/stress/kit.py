"""Shared tools for the stress test: a pretend Zerodha that behaves more like the real one
(big orders can be sliced, requests are timed, any number of instruments), a clock that moves
forward whenever the website has to wait, and the safety checks every scenario must pass.

Nothing here talks to the internet. The real Zerodha is never touched.
"""
import math
import sys
import time
import traceback
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

CODE = Path(__file__).resolve().parent.parent
for folder in (CODE, CODE / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

from algotrade.broker.kite_client import KiteClient, KiteError          # noqa: E402
from algotrade.broker.zerodha import ZerodhaBroker           # noqa: E402
from algotrade.services.engine import Engine                 # noqa: E402
from algotrade.storage.database import Repository           # noqa: E402
import fake_kite                                             # noqa: E402
from fake_kite import FakeKite, SilentFeed, frame, full_packet, position, CE, EXPIRING   # noqa: E402

IST = timezone(timedelta(hours=5, minutes=30))
LOT = 65
KEY = "NFO:NIFTY26DEC25000CE:NRML"            # the sold leg
HEDGE = "NFO:NIFTY26D0824500PE:NRML"          # the bought leg


# ----- what a scenario reports -----

@dataclass
class Result:
    group: str
    name: str
    what: str
    status: str = "PASS"                       # PASS, FAIL (must never happen), NOTE (to know), ERROR (crash)
    seconds: float = 0.0
    detail: str = ""
    metrics: dict = field(default_factory=dict)
    tables: dict = field(default_factory=dict)      # name -> list of row dicts, for the Excel report


class Checker:
    """Collects what went wrong instead of stopping at the first problem."""

    def __init__(self):
        self.failures, self.notes, self.metrics, self.tables = [], [], {}, {}

    def expect(self, condition, text):
        if not condition:
            self.failures.append(text)
        return bool(condition)

    def note(self, text):
        self.notes.append(text)

    def metric(self, name, value):
        self.metrics[name] = value

    def table(self, name, rows):
        self.tables[name] = rows


REGISTRY = []


def scenario(group, name, what):
    def register(function):
        REGISTRY.append((group, name, what, function))
        return function
    return register


def run_scenario(group, name, what, function) -> Result:
    checker, started = Checker(), time.perf_counter()
    result = Result(group, name, what)
    try:
        function(checker)
    except Exception:                                     # the website (or this test) crashed
        result.status = "ERROR"
        result.detail = "".join(traceback.format_exc().splitlines(keepends=True)[-6:]).strip()
    else:
        result.status = "FAIL" if checker.failures else "NOTE" if checker.notes else "PASS"
        result.detail = " | ".join(checker.failures + checker.notes)
    result.seconds = round(time.perf_counter() - started, 2)
    result.metrics = dict(checker.metrics)
    result.tables = dict(checker.tables)
    return result


# ----- a clock that moves when the website waits -----

class VClock:
    def __init__(self, *parts):
        self.now = datetime(*(parts or (2026, 12, 4, 11, 0)), tzinfo=IST).timestamp()

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds

    def set(self, *parts):
        self.now = datetime(*parts, tzinfo=IST).timestamp()


class RealClock:
    """Runs at normal speed from a chosen moment of the market day. For tests that must feel real waiting."""

    def __init__(self, *parts):
        self.base = datetime(*(parts or (2026, 12, 4, 11, 0)), tzinfo=IST).timestamp()
        self.started = time.monotonic()

    def __call__(self):
        return self.base + (time.monotonic() - self.started)

    @property
    def now(self):
        return self()

    def advance(self, seconds):
        pass

    def set(self, *parts):
        self.base, self.started = datetime(*parts, tzinfo=IST).timestamp(), time.monotonic()


# ----- a pretend Zerodha with slicing, timing and any number of instruments -----

class StressKite(FakeKite):
    def __init__(self, clock):
        super().__init__()
        self.clock = clock
        self.freeze = 1950                       # largest plain order: 30 lots of 65 (an assumption, set per scenario)
        self.max_slices = 10                     # Zerodha's documents: at most 10 slices from one slicing request
        self.over_limit = "refuse"               # more than that: "refuse" the request, or "cut" it to the first slices
        self.inherit_tag = True                  # do slices keep our order tag? (the documents do not say)
        self.minute_limit, self.day_limit = 400, 5000   # orders a minute and a day, as documented
        self.made = []                           # time of every order made, slices included
        self.slice_refuse_every = 0              # every Nth slice is refused
        self.limit_429 = 0                       # the next N order requests answer "too many requests"
        self.log = []                            # (virtual time, method, path)
        self.order_requests = []                 # (time, quantity, autoslice, answer)
        self.extra = {}                          # symbol -> (token, strike) for generated instruments
        self.prices = {}                         # name -> price, for the quote endpoint
        self.positions = []
        self.fail_after = None                   # callable(path) -> status code to answer, or None

    # ----- building positions -----

    def add_leg(self, symbol, quantity, price=190.0, entry=182.0, token=None, strike=25000, kind="CE", product="NRML"):
        token = token or (5000 + len(self.extra))
        self.extra[symbol] = (token, strike, kind)
        self.positions.append(position(quantity, price=price, entry=entry, symbol=symbol, token=token, product=product))
        return f"NFO:{symbol}:{product}"

    def instrument_rows(self):
        rows = []
        for symbol, (token, strike, kind) in self.extra.items():
            rows.append(f"{token},{token},{symbol},NIFTY,0,2026-12-29,{strike},0.05,{LOT},{kind},NFO-OPT,NFO")
        return "\n".join(rows)

    # ----- requests -----

    def __call__(self, method, url, headers, body):
        path = url.split("api.kite.trade", 1)[1]
        bare = path.split("?")[0]
        self.log.append((self.clock(), method, bare))
        if self.fail_after:
            code = self.fail_after(method, bare)
            if code:
                data = {"status": "error", "message": "Injected failure", "error_type": "GeneralException"}
                return code, json_dumps(data)
        if bare == "/instruments/NFO":
            base = fake_kite.FILES["/instruments/NFO"]
            fake_kite.FILES["/instruments/NFO"] = base + (self.instrument_rows() + "\n" if self.extra else "")
            try:
                return super().__call__(method, url, headers, body)
            finally:
                fake_kite.FILES["/instruments/NFO"] = base
        if bare == "/quote":
            names = urllib.parse.parse_qs(path.split("?", 1)[1]).get("i", []) if "?" in path else []
            data = {name: {"last_price": self.prices.get(name, self.price), "timestamp": "2026-12-03 11:00:00",
                           "ohlc": {"open": 1, "high": 2, "low": 1, "close": 1},
                           "depth": {"buy": [{"price": self.prices.get(name, self.price) - 0.1}],
                                     "sell": [{"price": self.prices.get(name, self.price) + 0.1}]}}
                    for name in names}
            return 200, json_dumps({"status": "success", "data": data})
        return super().__call__(method, url, headers, body)

    def _place(self, form):
        quantity = int(form["quantity"])
        sliced = form.get("autoslice") == "true"
        if self.limit_429 > 0:
            self.limit_429 -= 1
            self.order_requests.append((self.clock(), quantity, sliced, "429"))
            return 429, {"status": "error", "message": "Too many requests", "error_type": "NetworkException"}
        if not sliced or quantity < self.freeze or self.behaviour == "lost":
            try:
                answer = super()._place(form)
            except Exception:
                self.order_requests.append((self.clock(), quantity, sliced, "no reply"))
                raise
            self.order_requests.append((self.clock(), quantity, sliced, answer[0]))
            if answer[0] == 200:
                self.made.append(self.clock())
            return answer
        pieces = math.ceil(quantity / self.freeze)
        if self.max_slices and pieces > self.max_slices:
            if self.over_limit == "refuse":          # Zerodha's documents do not say which of the two happens
                self.order_requests.append((self.clock(), quantity, True, "too many slices"))
                return 400, {"status": "error", "error_type": "InputException",
                             "message": f"Order would need {pieces} slices, at most {self.max_slices} allowed."}
            quantity = self.max_slices * self.freeze   # "cut": only the first slices are made, no error
            pieces = self.max_slices
        if self._over_order_limits(pieces):
            self.order_requests.append((self.clock(), quantity, True, "429"))
            return 429, {"status": "error", "message": "Too many requests", "error_type": "NetworkException"}
        children, left, number = [], quantity, 0
        lost_answer = self.behaviour == "no_reply"
        if lost_answer:
            self.behaviour = "fill"                      # every slice is made and filled; only the answer is lost
        while left > 0:
            part, left, number = min(self.freeze, left), left - min(self.freeze, left), number + 1
            if self.slice_refuse_every and number % self.slice_refuse_every == 0:
                children.append({"error": {"message": "Slice refused (test)"}})
                continue
            code, data = super()._place({**{k: v for k, v in form.items() if k != "autoslice"},
                                         "quantity": str(part)})
            if code == 200 and not self.inherit_tag:     # the documents do not say if slices keep our tag
                self.order(data["data"]["order_id"])["tag"] = None
            self.made.append(self.clock())
            children.append({"order_id": data["data"]["order_id"]} if code == 200
                            else {"error": {"message": data.get("message", "refused")}})
        self.order_requests.append((self.clock(), quantity, True, f"{len(children)} slices"))
        if lost_answer:                                  # the slices were made, the answer is lost
            self.behaviour = "no_reply"
            raise KiteError("Zerodha not reachable (TimeoutError)")
        self.next_id += 1                              # as documented: our own id first, then one entry per slice
        return 200, {"status": "success", "data": {"order_id": str(self.next_id), "children": children}}

    def _over_order_limits(self, count) -> bool:
        """Zerodha's own limits: 400 orders a minute and 5000 a day. Each slice is one order."""
        now = self.clock()
        recent = sum(1 for t in self.made if now - t < 60)
        return recent + count > self.minute_limit or len(self.made) + count > self.day_limit


def json_dumps(data):
    import json
    return json.dumps(data).encode()


# ----- a website engine on that pretend Zerodha -----

class StressSite:
    """The real engine and the real Zerodha client, on the pretend Zerodha. Time is virtual."""

    def __init__(self, path, lots=1, hedge_lots=0, when=(2026, 12, 4, 11, 0), price=190.0, mode="live",
                 freeze=1950, exit_limit=None, positions=True, real_time=False):
        self.real_time = real_time
        self.path, self.clock, self.down = path, (RealClock if real_time else VClock)(*when), False
        self.mode, self.lots, self.hedge_token = [mode], max(lots, 1), None
        self.fake = StressKite(self.clock)
        self.fake.price = price
        self.fake.freeze = freeze
        if positions:
            self.fake.positions = [position(-LOT * lots, price=price)] if lots else []
            if hedge_lots:
                self.fake.prices["NFO:" + EXPIRING[1]] = 40.0
                self.hedge_token = EXPIRING[2]
                self.fake.positions.append(position(LOT * hedge_lots, price=40.0, entry=35.0,
                                                    symbol=EXPIRING[1], token=EXPIRING[2]))
        self.start()
        if exit_limit is not None:
            self.engine.set_exit_limit(exit_limit, "stress")

    def network(self, method, url, headers, body):
        if self.down:
            from algotrade.broker.kite_client import KiteError
            raise KiteError("Zerodha not reachable")
        return self.fake(method, url, headers, body)

    def start(self):
        kite = KiteClient("apikey", "token", transport=self.network,
                          sleep=time.sleep if self.real_time else self.clock.advance,
                          clock=self.clock, may_send=lambda: self.mode[0] == "live")
        self.broker = ZerodhaBroker(kite, clock=self.clock, feed_factory=SilentFeed, threads=False)
        self.broker.start()
        self.engine = Engine(self.broker, Repository(self.path), clock=self.clock, enforce_hours=True,
                             mode=lambda: self.mode[0])

    def restart(self):
        """A restart takes a few seconds on a real server."""
        self.engine.repo.close()
        self.clock.advance(8.0)
        self.start()

    def close(self):
        try:
            self.engine.repo.close()
        except Exception:
            pass

    # ----- time -----

    def step(self, seconds=0.5):
        self.clock.advance(seconds)
        self.broker.run_once()
        self.engine.step()

    def run(self, seconds, every=0.5):
        end = self.clock.now + seconds
        while self.clock.now < end - 1e-9:
            self.step(min(every, end - self.clock.now))

    def refresh(self):
        self.clock.advance(3.1)
        self.broker.run_once()

    # ----- prices -----

    def tick(self, token, price, gap=0.1):
        self.broker.on_binary(frame(full_packet(token, price, price - gap, price + gap, int(self.clock.now))))

    def move(self, price, token=CE[2]):
        """Price moves for every instrument, through the WebSocket and the backup requests alike."""
        self.fake.price = price
        self.clock.advance(0.3)
        self.tick(token, price)
        if self.hedge_token:
            self.tick(self.hedge_token, 40.0)               # the hedge price does not move
        self.broker.run_once()
        self.engine.step()

    # ----- combos -----

    def combo(self, keys=(KEY,), stoploss=None, target=None, buffer=0):
        """Default stoploss is 1,500 a lot: the position is fine at 190 and far past it at 230."""
        stoploss = -1500 * self.lots if stoploss is None else stoploss
        combo_id = self.engine.combine(list(keys))
        self.engine.update_rule(combo_id, {"stoploss": stoploss, "target": target, "buffer": buffer}, 1)
        return combo_id

    def card(self, combo_id):
        return next(c for c in self.engine.state()["combos"] if c["id"] == combo_id)

    def status(self, combo_id):
        return self.card(combo_id)["status"]

    def held(self):
        return {f"{l['exchange']}:{l['tradingsymbol']}:{l['product']}": l["quantity"] for l in self.fake.positions}

    def alerts(self, kind=None):
        return [a for a in self.engine.state()["alerts"] if kind in (None, a["kind"])]

    def alert_text(self, kind):
        return " | ".join(a["text"] for a in self.alerts(kind))

    def fire(self, price=230.0):
        self.move(price)
        self.step(0.5)

    def settle(self, combo_id, limit=120.0):
        """Runs time on until the exit is no longer in progress. Returns the virtual seconds it took."""
        started = self.clock.now
        while self.clock.now - started < limit and self.status(combo_id) == "exiting":
            self.step(0.5)
        return round(self.clock.now - started, 1)


# ----- the safety checks: what must never happen -----

def window_max(times, width=1.0):
    """The most requests that fell inside any `width` seconds."""
    best, start = 0, 0
    times = sorted(times)
    for end, moment in enumerate(times):
        while moment - times[start] >= width:
            start += 1
        best = max(best, end - start + 1)
    return best


def safety(site, start, c, hand_closed=(), grew=False):
    """`start`: key -> quantity held when the exit began. Records anything that breaks a rule."""
    fake = site.fake
    ours = [o for o in fake.orders if (o.get("tag") or "").startswith("AT")]
    for key, quantity in start.items():
        exchange, symbol, product = key.split(":")
        close_side = "BUY" if quantity < 0 else "SELL"
        mine = [o for o in ours if o["tradingsymbol"] == symbol and o["product"] == product]
        c.expect(all(o["transaction_type"] == close_side for o in mine),
                 f"{symbol}: an order went the wrong way (it would open or grow a position)")
        filled = sum(o["filled_quantity"] for o in mine)
        if key not in hand_closed:
            c.expect(filled <= abs(quantity), f"{symbol}: orders filled {filled}, more than the {abs(quantity)} open")
        final = site.held().get(key, 0)
        c.expect(final == 0 or (final > 0) == (quantity > 0), f"{symbol}: the position flipped to {final}")
        if not grew:
            c.expect(abs(final) <= abs(quantity), f"{symbol}: the position grew to {abs(final)} from {abs(quantity)}")
    other = [t for t, method, path in fake.log if path != "/quote" and not path.startswith("/instruments")]
    quote = [t for t, method, path in fake.log if path == "/quote"]
    c.metric("most requests in one second (limit 10)", window_max(other))
    c.metric("most price requests in one second (limit 1)", window_max(quote))
    c.expect(window_max(other) <= 10, f"{window_max(other)} requests in one second: above Zerodha's limit of 10")
    c.expect(window_max(quote) <= 1, f"{window_max(quote)} price requests in one second: above the limit of 1")
    for combo in site.engine.state()["combos"]:
        if combo["status"] == "closed":
            for leg in combo["legs"]:
                if leg["key"] in start and key_open(site, leg["key"]):
                    c.expect(False, f"{combo['name']} says closed, but {leg['key']} is still open on Zerodha")


def key_open(site, key):
    return bool(site.held().get(key, 0))
