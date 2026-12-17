"""A real Zerodha account: reads positions, trades and prices. Orders go through a desk
(`broker.desk`) and only while the website is Live."""
import csv
import io
import json
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone

from algotrade import config
from algotrade.broker.desks import LiveDesk, PretendDesk
from algotrade.broker.kite_client import KiteError, SessionExpired
from algotrade.broker.kite_feed import KiteFeed, parse_frame
from algotrade.broker.telemetry import Telemetry
from algotrade.core.hours import market_window
from algotrade.core.models import Fill, Leg, Quote
from algotrade.core.names import title_of

IST = timezone(timedelta(hours=5, minutes=30))
POSITIONS_EVERY, HOLDINGS_EVERY = 3.0, 60.0
FEED_SILENT_SECONDS = 1.0        # no WebSocket price for this long: ask for prices directly (changed from 3 s on 2026-12-15)
PRICES_LOST_SECONDS = 5.0        # then the rules stop
STUCK_FEED_SECONDS = 10.0        # connected and answering, but no price this long while trading: reconnect
ACCOUNT_LOST_SECONDS = 15.0
EXCHANGES = ("NFO", "BFO", "NSE", "BSE")
MAIN_INDICES = ("NIFTY 50", "SENSEX", "INDIA VIX")      # the order in the top bar


class ZerodhaBroker:
    simulated_only = True

    def __init__(self, client, clock=time.time, feed_factory=KiteFeed, threads=True):
        self.client, self.clock, self.threads = client, clock, threads
        self.telemetry = client.telemetry = Telemetry(clock=clock)
        self.feed = feed_factory(client.api_key, client.access_token, self.on_binary,
                                 self.on_text, telemetry=self.telemetry)
        self.lock = threading.RLock()
        self.revision = 0
        self.skipped = 0                     # commodity and currency positions
        self._instruments = {}               # (exchange, symbol) -> (underlying, kind, expiry, lot, strike)
        self._positions, self._holdings = {}, {}
        self._booked = []                    # today's already-closed profit and loss, per line
        self._tokens = {}                    # token -> set of keys
        self._names = {}                     # key -> "EXCHANGE:SYMBOL"
        self._quotes, self._source = {}, {}
        self._indices = {}                   # token -> dict
        self._fills, self._seen_trades = [], set()
        self._baseline_trades, self._offline = [], []     # trades found at start, and those missed
        self._account_ok = self._feed_ok = self._backup_ok = 0.0
        self._next_positions = self._next_holdings = self._next_quotes = 0.0
        self._forced_reconnect = 0.0
        self._said_zero = {}
        self._expired = False
        self._stop = threading.Event()

    # ----- start and the background loop -----

    def start(self):
        """Loads everything once. Raises if Zerodha cannot be read."""
        self._load_instruments()
        self._refresh_account(baseline=True)
        self._refresh_holdings()
        self._poll_quotes()
        self.feed.start()
        if self.threads:
            threading.Thread(target=self._loop, daemon=True).start()

    def stop(self):
        self._stop.set()
        self.feed.stop()

    def _loop(self):
        while not self._stop.wait(0.2):
            try:
                self.run_once()
            except Exception as error:
                print(f"Zerodha reader problem: {type(error).__name__}")

    def run_once(self):
        """Each kind of request on its own: one failing must never hold back the others."""
        if self._expired:
            return
        now = self.clock()
        steps = []
        if now >= self._next_positions:
            steps.append((self._refresh_account, "_next_positions", POSITIONS_EVERY))
        if now >= self._next_holdings:
            steps.append((self._refresh_holdings, "_next_holdings", HOLDINGS_EVERY))
        if (now - self._feed_ok >= FEED_SILENT_SECONDS and now >= self._next_quotes
                and not self._quiet_after_hours()):
            steps.append((self._poll_quotes, "_next_quotes", 1.0))
        self._reconnect_if_stuck(now)
        for call, retry, delay in steps:
            try:
                call()
            except SessionExpired:
                self._expired = True
                return
            except KiteError as error:
                print(error)
                setattr(self, retry, self.clock() + delay)

    def _reconnect_if_stuck(self, now):
        """Zerodha answers with its small heartbeat but sends no prices while the market trades.

        The feed only reconnects when even the heartbeat stops, so this case is handled here.
        At most once every 30 seconds."""
        since = max(self._feed_ok, self.telemetry.connected_since or 0.0)
        age = self.telemetry.heartbeat_age()
        if (self.feed.tokens and self.telemetry.connected_since and age is not None and age < PRICES_LOST_SECONDS
                and now - since >= STUCK_FEED_SECONDS and now - self._forced_reconnect >= 3 * STUCK_FEED_SECONDS
                and market_window(datetime.fromtimestamp(now, IST)) == "open"):
            self._forced_reconnect = now
            self.feed.reconnect("heartbeats but no prices")

    def _quiet_after_hours(self) -> bool:
        """Outside market hours prices do not move: the "alive" signal is enough."""
        moment = datetime.fromtimestamp(self.clock(), IST)
        closed = market_window(moment) == "closed"
        age = self.telemetry.heartbeat_age()
        return closed and age is not None and age < PRICES_LOST_SECONDS and bool(self._backup_ok)

    # ----- reading the account -----

    def _load_instruments(self):
        for exchange in EXCHANGES:
            for row in csv.DictReader(io.StringIO(self.client.get_text(f"/instruments/{exchange}"))):
                if row["segment"] == "INDICES":
                    token = int(row["instrument_token"])
                    name = row["tradingsymbol"]
                    if f"{exchange}:{name}" not in config.INDICES:
                        continue
                    self._indices[token] = {"name": name, "exchange": exchange, "last": None,
                                            "open": None, "high": None, "low": None, "close": None}
                else:
                    self._instruments[(exchange, row["tradingsymbol"])] = (
                        row["name"] or row["tradingsymbol"], row["instrument_type"], row["expiry"],
                        int(float(row.get("lot_size") or 0)), row.get("strike") or "")
        self.feed.subscribe(self._indices)

    def title(self, symbol):
        """The readable name of a future or option; any other word comes back unchanged."""
        for exchange in ("NFO", "BFO"):
            row = self._instruments.get((exchange, symbol))
            if row:
                return title_of(symbol, row[0], row[1], row[2], row[4])
        return symbol

    def _leg(self, item, quantity, product, segment):
        exchange, symbol = item["exchange"], item["tradingsymbol"]
        underlying, kind, expiry, lot, _ = self._instruments.get((exchange, symbol),
                                                 (symbol, "EQ", "", 0, ""))
        suffix = "HOLDING" if segment == "HOLDING" else product
        key = f"{exchange}:{symbol}:{suffix}"
        self._tokens.setdefault(int(item["instrument_token"]), set()).add(key)
        self._names[key] = f"{exchange}:{symbol}"
        return Leg(key, symbol, underlying, kind, product, int(quantity),
                   float(item["average_price"]), float(item.get("multiplier") or 1), segment,
                   expiry, lot)

    def refresh_account(self):
        """Look at positions and trades right now (used while an exit is finishing)."""
        self._refresh_account()

    def desk(self, mode):
        """What the exit uses to read and send orders. Practice only pretends."""
        live = LiveDesk(self)
        return PretendDesk(live, self, self.clock) if mode == "practice" else live

    def _refresh_account(self, baseline=False):
        # Trades are read first so a new position is never seen long before its trade.
        trades = self.client.get("/trades")
        net = self.client.get("/portfolio/positions")["net"]
        with self.lock:
            positions, booked, skipped = {}, [], 0
            for item in net:
                if item["exchange"] not in EXCHANGES:
                    skipped += bool(item["quantity"])
                    continue
                row = self._booked_row(item)
                if row:
                    booked.append(row)
                if not item["quantity"]:
                    continue
                leg = self._leg(item, item["quantity"], item["product"], "FO")
                positions[leg.key] = leg
                self._seed_quote(leg.key, item.get("last_price"))
            if baseline:
                self._baseline_trades = list(trades)
            for item in trades:
                if item["trade_id"] in self._seen_trades:
                    continue
                self._seen_trades.add(item["trade_id"])
                if not baseline:
                    sign = 1 if item["transaction_type"] == "BUY" else -1
                    key = f"{item['exchange']}:{item['tradingsymbol']}:{item['product']}"
                    self._fills.append(Fill(key, sign * int(item["quantity"]),
                                            float(item["average_price"])))
            self._positions, self._booked, self.skipped = positions, booked, skipped
            self.revision += 1
            self._account_ok = self.clock()
            self._next_positions = self.clock() + POSITIONS_EVERY
        self._subscribe_held()

    @staticmethod
    def _booked_row(item):
        """The already-closed part of a line: Zerodha's P&L for it, less the part still open."""
        if item.get("pnl") is None:
            return None
        quantity = item["quantity"]
        still_open = 0.0 if not quantity else (
            (float(item["last_price"]) - float(item["average_price"]))
            * quantity * float(item.get("multiplier") or 1))
        amount = round(float(item["pnl"]) - still_open, 2)
        if not amount:
            return None
        return {"key": f"{item['exchange']}:{item['tradingsymbol']}:{item['product']}",
                "symbol": item["tradingsymbol"], "product": item["product"],
                "quantity": quantity, "booked": amount}

    def booked(self) -> list:
        with self.lock:
            return [dict(row) for row in self._booked]

    def _refresh_holdings(self):
        # Set first: if this request keeps failing it must not hold back the prices.
        self._next_holdings = self.clock() + HOLDINGS_EVERY
        items = self.client.get("/portfolio/holdings")
        with self.lock:
            holdings = {}
            for item in items:
                quantity = item["quantity"] + item.get("t1_quantity", 0)
                if quantity:
                    leg = self._leg(item, quantity, "CNC", "HOLDING")
                    holdings[leg.key] = leg
                    self._seed_quote(leg.key, item.get("last_price"))
            self._holdings = holdings
        self._subscribe_held()

    def _subscribe_held(self):
        with self.lock:
            held = set(self._positions) | set(self._holdings)
            tokens = [t for t, keys in self._tokens.items() if keys & held]
        self.feed.subscribe(tokens)

    # ----- prices -----

    def _seed_quote(self, key, last):
        """A first price from the account list, replaced as soon as a real quote arrives."""
        if key not in self._quotes and last:
            self._quotes[key] = Quote(float(last), None, None, 0)

    def _store(self, key, quote, source):
        """Reject strictly older prices. After a source change wait for a later second.

        A price of 0 (an option that has not traded, or a broken tick) is never a real price: for a bought
        option it would look like a total loss and fire the stoploss. The last good price is kept."""
        if not quote.last or quote.last <= 0:
            self._ignored_price(key)
            return
        old = self._quotes.get(key)
        if old and quote.ts:
            if quote.ts < old.ts:
                return
            if quote.ts == old.ts and self._source.get(key) not in (None, source):
                return
        self._quotes[key], self._source[key] = quote, source

    def _ignored_price(self, key):
        """Said once a minute for each instrument, in the Live log on the Terminal page."""
        now = self.clock()
        if now - self._said_zero.get(key, -60) >= 60:
            self._said_zero[key] = now
            self.telemetry.note(f"Ignored a price of 0 for {key.split(':')[1]}: the last good price is kept")

    def on_binary(self, data: bytes):
        ticks = parse_frame(data)
        if not ticks:
            return
        self.telemetry.feed_ticks(len(ticks), max(tick["ts"] for tick in ticks))
        with self.lock:
            self._feed_ok = self.clock()
            for tick in ticks:
                if tick["token"] in self._indices:
                    self._indices[tick["token"]].update(
                        {k: tick[k] for k in ("last", "open", "high", "low", "close") if k in tick})
                for key in self._tokens.get(tick["token"], ()):
                    self._store(key, Quote(tick["last"], tick["bid"], tick["ask"], tick["ts"],
                                           tick.get("traded", 0)), "feed")

    def on_text(self, message: str):
        try:
            kind = json.loads(message).get("type")
        except (ValueError, AttributeError):
            return
        if kind == "order":                  # something traded: look again soon
            self._next_positions = min(self._next_positions, self.clock() + 0.5)

    def _poll_quotes(self):
        """Backup prices, at most about once a second, up to 500 instruments."""
        with self.lock:
            held = list(self._positions) + list(self._holdings)
            indices = {f"{i['exchange']}:{i['name']}": t for t, i in self._indices.items()}
            main = [n for n in indices if n.split(":", 1)[1] in MAIN_INDICES]
            others = [n for n in indices if n not in main]
        wanted = (list(dict.fromkeys(self._names[k] for k in held)) + main + others)[:500]
        if not wanted:
            self._backup_ok = self.clock()
            return
        data = self.client.get("/quote", {"i": wanted})
        with self.lock:
            for key in held:
                item = data.get(self._names[key])
                if not item:
                    continue
                depth = item.get("depth") or {}
                best = lambda side: (depth.get(side) or [{}])[0].get("price") or None
                self._store(key, Quote(float(item["last_price"]), best("buy"), best("sell"),
                                       self._seconds(item.get("timestamp")),
                                       self._seconds(item.get("last_trade_time"))), "backup")
            for name, token in indices.items():
                item = data.get(name)
                if item:
                    self._indices[token].update(last=item["last_price"], **{
                        k: item.get("ohlc", {}).get(k) for k in ("open", "high", "low", "close")})
            self._backup_ok = self.clock()

    @staticmethod
    def _seconds(text) -> int:
        try:
            return int(datetime.strptime(text, "%Y-%m-%d %H:%M:%S").replace(tzinfo=IST).timestamp())
        except (TypeError, ValueError):
            return 0

    # ----- the broker interface -----

    def step(self):
        pass                                 # the background loop does the reading

    def health(self) -> tuple:
        now = self.clock()
        if self._expired:
            return False, "Zerodha session ended. Log in to Zerodha again."
        if now - self._account_ok > ACCOUNT_LOST_SECONDS:
            return False, "Positions are not updating from Zerodha."
        quiet = self._quiet_after_hours()
        if not quiet and now - max(self._feed_ok, self._backup_ok) > PRICES_LOST_SECONDS:
            return False, "No fresh prices from Zerodha."
        if not quiet and now - self._feed_ok > FEED_SILENT_SECONDS:
            return True, "Backup prices"
        return True, "Live prices"

    def prices_flowing(self) -> bool:
        """The WebSocket is delivering prices."""
        return self.clock() - self._feed_ok <= FEED_SILENT_SECONDS

    def feed_alive(self) -> bool:
        """The WebSocket connection at least answers, with or without prices."""
        age = self.telemetry.heartbeat_age()
        return self.prices_flowing() or (age is not None and age < PRICES_LOST_SECONDS)

    def last_update(self):
        """When prices last arrived from Zerodha, or None if they never did."""
        return max(self._feed_ok, self._backup_ok) or None

    def stats(self) -> dict:
        """For the Terminal page. Contains no keys or tokens."""
        with self.lock:
            counts = {"subscribed": len(self.feed.tokens), "positions": len(self._positions),
                      "holdings": len(self._holdings), "indices": len(self._indices)}
        now = self.clock()
        source = ("feed" if now - self._feed_ok <= FEED_SILENT_SECONDS
                  else "waiting (market closed)" if self._quiet_after_hours() else "backup requests")
        return {**self.telemetry.snapshot(), "counts": counts, "price_source": source,
                "price_status": self.price_status(),
                "positions_every": POSITIONS_EVERY, "holdings_every": HOLDINGS_EVERY}

    def price_status(self) -> dict:
        """Where prices come from right now, for the plain sentence at the top of the Terminal page."""
        now = self.clock()
        healthy, text = self.health()
        if market_window(datetime.fromtimestamp(now, IST)) == "closed":
            status = "closed"
        elif not healthy:
            status = "lost"
        elif now - self._feed_ok > FEED_SILENT_SECONDS:
            status = "backup"
        else:
            status = "live"
        newest, feed = max(self._feed_ok, self._backup_ok), self._feed_ok
        return {"status": status, "note": text,
                "price_age": round(now - newest, 1) if newest else None,
                "feed_age": round(now - feed, 1) if feed else None}

    def positions(self) -> list:
        with self.lock:
            return [replace(leg) for leg in self._positions.values()]

    def holdings(self) -> list:
        with self.lock:
            return [replace(leg) for leg in self._holdings.values()]

    def quotes(self) -> dict:
        with self.lock:
            return dict(self._quotes)

    def indices(self) -> list:
        with self.lock:
            ready = [dict(i) for i in self._indices.values()
                     if None not in (i["last"], i["close"], i["high"], i["low"]) and i["close"]]
        order = {name: n for n, name in enumerate(MAIN_INDICES)}
        return sorted(ready, key=lambda i: (order.get(i["name"], len(order)), i["name"]))

    def fills_since(self, cursor: int) -> tuple:
        with self.lock:
            return list(self._fills[cursor:]), len(self._fills)

    @staticmethod
    def _fill(item) -> Fill:
        sign = 1 if item["transaction_type"] == "BUY" else -1
        return Fill(f"{item['exchange']}:{item['tradingsymbol']}:{item['product']}",
                    sign * int(item["quantity"]), float(item["average_price"]))

    def _today(self) -> str:
        return datetime.fromtimestamp(self.clock(), IST).date().isoformat()

    def snapshot(self) -> dict:
        """The trades already counted today, so a restart can book the ones it missed."""
        return {"day": self._today(), "seen": sorted(self._seen_trades)}

    def restore(self, data: dict) -> None:
        if data.get("day") == self._today():
            counted = set(data.get("seen", ()))
            self._offline = [self._fill(t) for t in self._baseline_trades
                             if t["trade_id"] not in counted]

    def offline_fills(self) -> list:
        """Today's trades made while the website was not running."""
        fills, self._offline = self._offline, []
        return fills
