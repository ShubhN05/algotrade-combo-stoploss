"""A website engine on a pretend Zerodha that has an order desk, for the exit tests."""
from algotrade.broker.kite_client import KiteClient
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.services.engine import Engine
from algotrade.storage.database import Repository
from fake_kite import CE, EXPIRING, FakeKite, SilentFeed, position
from test_alerts import Clock, Site

KEY = "NFO:NIFTY26DEC25000CE:NRML"          # sold 65 at 182
HEDGE = "NFO:NIFTY26D0824500PE:NRML"        # bought 65 at 35
MIS = "NFO:NIFTY26DEC25000CE:MIS"


class ExitSite(Site):
    """Like the alert tests' site, plus a mode (readonly, practice or live) and a hedge position."""

    def __init__(self, path, mode="live", hedge=True, when=(2026, 12, 4, 11, 0), price=190.0,
                 shares=False):
        self.mode = [mode]
        self.path, self.clock, self.down = path, Clock(*when), False
        self.fake = FakeKite()
        self.fake.positions[0]["last_price"] = self.fake.price = price
        if shares:
            self.fake.positions.append(position(10, price=1550.0, entry=1500.0, exchange="NSE",
                                                symbol="INFY", token=222, product="MIS"))
        if hedge:
            self.fake.positions.append(position(65, price=40.0, entry=35.0, symbol=EXPIRING[1],
                                                token=EXPIRING[2]))
        self.start()

    def start(self):
        kite = KiteClient("apikey", "token", transport=self.network, sleep=lambda s: None,
                          clock=self.clock, may_send=lambda: self.mode[0] == "live")
        self.broker = ZerodhaBroker(kite, clock=self.clock, feed_factory=SilentFeed, threads=False)
        self.broker.start()
        self.engine = Engine(self.broker, Repository(self.path), clock=self.clock,
                             enforce_hours=True, mode=lambda: self.mode[0])

    def restart(self):
        self.engine.repo.close()
        self.start()

    def refresh(self):
        """The website looks at Zerodha's positions again (after a test changed them)."""
        self.clock.now += 3.1
        self.broker.run_once()

    # ----- time and prices -----

    def step(self, seconds=0.5):
        self.clock.now += seconds
        self.broker.run_once()
        self.engine.step()

    def run(self, seconds, every=0.5):
        end = self.clock.now + seconds
        while self.clock.now < end - 1e-9:
            self.step(min(every, end - self.clock.now))

    def move(self, price):
        self.fake.price = price
        self.step(0.5)

    # ----- the combos -----

    def combo(self, keys=(KEY,), stoploss=-2000, target=None, buffer=0):
        combo_id = self.engine.combine(list(keys))
        self.engine.update_rule(combo_id, {"stoploss": stoploss, "target": target, "buffer": buffer}, 1)
        return combo_id

    def fire(self, combo_id=None, price=230.0):
        """The price runs through the stoploss: P&L -3,120 on the sold leg."""
        self.move(price)
        self.step(0.5)

    def card(self, combo_id):
        return next(c for c in self.engine.state()["combos"] if c["id"] == combo_id)

    def status(self, combo_id):
        return self.card(combo_id)["status"]

    def texts(self):
        return " | ".join(a["text"] for a in self.engine.repo.activity())

    def alert_texts(self, kind):
        return " | ".join(a["text"] for a in self.alerts(kind))

    def held(self):
        return {f"{l['exchange']}:{l['tradingsymbol']}:{l['product']}": l["quantity"]
                for l in self.fake.positions}
