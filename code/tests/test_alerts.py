"""What must be shouted about: fired rules, lost protection and combos that need a look."""
from datetime import datetime, timedelta, timezone

import pytest

from algotrade.broker.kite_client import KiteClient, KiteError
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.services.engine import Engine
from algotrade.storage.database import Repository
from fake_kite import CE, FakeKite, SilentFeed, frame, full_packet, position, CE_NAME

IST = timezone(timedelta(hours=5, minutes=30))
KEY = "NFO:NIFTY26DEC25000CE:NRML"


class Clock:
    def __init__(self, *parts):
        self.set(*parts)

    def set(self, *parts):
        self.now = datetime(*parts, tzinfo=IST).timestamp()

    def __call__(self):
        return self.now


class Site:
    """A website engine reading a pretend Zerodha whose connection can be cut."""

    def __init__(self, path, clock):
        self.path, self.clock, self.fake, self.down = path, clock, FakeKite(), False
        self.start()

    def network(self, method, url, headers, body):
        if self.down:
            raise KiteError("Zerodha not reachable")
        return self.fake(method, url, headers, body)

    def start(self):
        kite = KiteClient("apikey", "token", transport=self.network, sleep=lambda s: None,
                          clock=self.clock)
        self.broker = ZerodhaBroker(kite, clock=self.clock, feed_factory=SilentFeed, threads=False)
        self.broker.start()
        self.engine = Engine(self.broker, Repository(self.path), clock=self.clock,
                             enforce_hours=True)

    def armed(self, **rule):
        combo = self.engine.combine([KEY])
        self.engine.update_rule(combo, rule, 1)
        return combo

    def push(self, price, gap=0.1, after=0.3):
        self.clock.now += after
        self.broker.on_binary(frame(full_packet(CE[2], price, price - gap, price + gap,
                                                int(self.clock.now))))
        self.broker.run_once()
        self.engine.step()

    def cut(self, seconds=6):
        self.down = True
        self.clock.now += seconds
        with pytest.raises(KiteError):
            self.broker.run_once() or self.broker._poll_quotes()
        self.engine.step()

    def alerts(self, kind=None):
        found = self.engine.state()["alerts"]
        return [a for a in found if kind in (None, a["kind"])]


@pytest.fixture
def site(tmp_path):
    made = []

    def start(*when):
        made.append(Site(tmp_path / "a.db", Clock(*(when or (2026, 12, 4, 11, 0)))))
        return made[-1]

    yield start
    for item in made:
        item.engine.repo.close()


def test_a_fired_rule_is_shouted_with_what_to_do(site):
    s = site()
    s.armed(stoploss=-2000, buffer=0)
    assert s.alerts() == []
    s.push(260.0)
    alert, = s.alerts("fired")
    assert "stoploss" in alert["text"]
    assert "Nothing was sent" in alert["text"] and "still open" in alert["text"]
    assert f"buy 65 {CE_NAME}" in alert["text"]
    s.push(261.0)
    assert len(s.alerts()) == 1


def test_setting_a_rule_that_is_not_reached_raises_no_alarm(site):
    s = site()
    s.armed(stoploss=-9000)
    s.push(190.0)
    assert s.alerts() == []


def test_lost_prices_are_shouted_once_and_their_return_is_told(site):
    s = site()
    s.armed(stoploss=-9000)
    s.engine.step()
    s.cut()
    s.engine.step()
    alert, = s.alerts("lost")
    assert "NOT PROTECTED" in alert["text"]
    s.down = False
    s.push(190.0)
    assert [a["kind"] for a in s.alerts() if a["kind"] != "feed"] == ["back", "lost"]       # newest first


def test_no_alarm_for_lost_prices_when_nothing_is_being_watched(site):
    s = site()
    s.engine.combine([KEY])                  # a combo without any rule
    s.cut()
    assert s.alerts() == []


def test_prices_lost_overnight_are_shouted_when_the_market_opens(site):
    s = site(2026, 12, 4, 15, 0)
    s.armed(stoploss=-9000)
    s.clock.set(2026, 12, 7, 8, 0)
    s.cut()
    assert s.alerts() == []
    s.clock.set(2026, 12, 7, 9, 16)
    s.engine.step()
    assert len(s.alerts("lost")) == 1


def test_a_change_on_zerodha_that_pauses_a_combo_is_shouted(site):
    s = site()
    s.armed(stoploss=-9000)
    s.fake.positions = [position(-130)]      # changed without a trade we saw
    for _ in range(4):
        s.clock.now += 4
        s.broker.run_once()
        s.engine.step()
    alert, = s.alerts("check")
    assert CE_NAME in alert["text"]


def test_a_change_while_the_website_was_closed_is_shouted(site):
    s = site()
    s.armed(stoploss=-9000)
    s.engine.repo.close()
    s.fake.positions = [position(-130)]
    s.start()
    alert, = s.alerts("check")
    assert "while offline" in alert["text"]
    s.engine.repo.close()
    s.start()                                # restarting again does not repeat it
    assert len(s.alerts()) == 1
