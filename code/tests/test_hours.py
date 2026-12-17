"""Market hours, including the change of 7 December 2026, against a pretend Zerodha."""
from datetime import date, datetime, time, timedelta, timezone

import pytest

from algotrade.broker.kite_client import KiteClient
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.core.hours import close_time, market_window
from algotrade.core.models import Leg
from algotrade.services.engine import Engine
from algotrade.storage.database import Repository
from fake_kite import CE, EXPIRING, FakeKite, SilentFeed, frame, full_packet, position, EXPIRING_NAME

IST = timezone(timedelta(hours=5, minutes=30))
KEY = "NFO:NIFTY26DEC25000CE:NRML"
EXPIRING_KEY = f"NFO:{EXPIRING[1]}:NRML"


def at(*parts):
    return datetime(*parts, tzinfo=IST)


def leg(exchange="NFO", underlying="NIFTY", kind="CE", expiry="2026-12-29"):
    return Leg(f"{exchange}:X:NRML", "X", underlying, kind, "NRML", -65, 100.0, expiry=expiry)


@pytest.mark.parametrize("day, item, closes", [
    (date(2026, 12, 4), leg(), time(15, 40)),
    (date(2026, 12, 3), leg("BFO", "SENSEX", expiry="2026-12-03"), time(15, 40)),
    (date(2026, 12, 7), leg(), time(15, 45)),
    (date(2026, 12, 8), leg(expiry="2026-12-08"), time(15, 30)),
    (date(2026, 12, 10), leg("BFO", "SENSEX", expiry="2026-12-10"), time(15, 30)),
    (date(2026, 12, 29), leg(underlying="RELIANCE", kind="FUT"), time(15, 45)),
    (date(2026, 12, 8), leg("NSE", "INFY", "EQ", ""), time(15, 30)),
], ids=["today", "expiry before the change", "new hours", "NIFTY expiry day",
        "SENSEX expiry day", "stock F&O on its expiry day", "shares"])
def test_close_time(day, item, closes):
    assert close_time(item, day) == closes


def test_market_window():
    assert market_window(at(2026, 12, 4, 9, 14, 59)) == "closed"
    assert market_window(at(2026, 12, 4, 9, 15, 0)) == "opening"
    assert market_window(at(2026, 12, 4, 9, 15, 15)) == "open"
    assert market_window(at(2026, 12, 4, 15, 40, 0)) == "open"
    assert market_window(at(2026, 12, 4, 15, 40, 1)) == "closed"
    assert market_window(at(2026, 12, 7, 15, 45, 0)) == "open"
    assert market_window(at(2026, 12, 7, 15, 45, 1)) == "closed"
    assert market_window(at(2026, 12, 5, 11, 0, 0)) == "closed"          # Saturday
    assert market_window(at(2026, 12, 4, 9, 15, 0), opening_wait=0) == "open"


def test_a_combo_stays_open_while_any_leg_still_trades():
    expiring, later = leg(expiry="2026-12-08"), leg()
    moment = at(2026, 12, 8, 15, 35)
    assert market_window(moment, [expiring]) == "closed"
    assert market_window(moment, [expiring, later]) == "open"


# ----- the rules with a pretend Zerodha -----

class Clock:
    def __init__(self, *parts):
        self.now = at(*parts).timestamp()

    def __call__(self):
        return self.now


def expiring_position():
    return position(-65, price=96, entry=110, symbol=EXPIRING[1], token=EXPIRING[2])


@pytest.fixture
def open_site(tmp_path):
    engines = []

    def start(clock, positions=None, fake=None):
        fake = fake or FakeKite()
        if positions:
            fake.positions = positions
        kite = KiteClient("apikey", "token", transport=fake, sleep=lambda s: None, clock=clock)
        broker = ZerodhaBroker(kite, clock=clock, feed_factory=SilentFeed, threads=False)
        broker.start()
        engine = Engine(broker, Repository(tmp_path / "h.db"), clock=clock, enforce_hours=True)
        engines.append(engine)
        return engine, broker, fake

    yield start
    for engine in engines:
        engine.repo.close()


def card(engine, combo_id):
    return next(c for c in engine.state()["combos"] if c["id"] == combo_id)


def arm(engine, combo_id, **changes):
    engine.update_rule(combo_id, changes, card(engine, combo_id)["version"])


def push(broker, clock, token, price):
    clock.now += 0.3
    broker.on_binary(frame(full_packet(token, price, price - 0.1, price + 0.1, int(clock.now))))


def test_expiry_date_is_read_from_the_instrument_list(open_site):
    _, broker, _ = open_site(Clock(2026, 12, 4, 11, 0))
    assert broker.positions()[0].expiry == "2026-12-29"


def test_stoploss_still_works_after_half_past_three(open_site):
    clock = Clock(2026, 12, 4, 15, 35)
    engine, broker, _ = open_site(clock)
    combo = engine.combine([KEY])
    arm(engine, combo, stoploss=-2000, buffer=0)
    push(broker, clock, CE[2], 260.0)
    engine.step()
    assert card(engine, combo)["status"] == "triggered"


def test_nothing_fires_after_the_close_and_the_card_says_so(open_site):
    clock = Clock(2026, 12, 4, 15, 41)
    engine, broker, _ = open_site(clock)
    combo = engine.combine([KEY])
    arm(engine, combo, stoploss=-2000, buffer=0)
    engine.set_paused(combo, True)
    engine.set_paused(combo, False)
    push(broker, clock, CE[2], 191.0)
    engine.step()
    assert card(engine, combo)["status"] == "market closed"


def test_expiring_index_leg_alone_stops_at_half_past_three(open_site):
    clock = Clock(2026, 12, 8, 15, 35)
    engine, broker, _ = open_site(clock, [expiring_position()])
    combo = engine.combine([EXPIRING_KEY])
    engine.update_rule(combo, {"target": 5000, "buffer": 0}, 1)
    push(broker, clock, EXPIRING[2], 1.0)
    engine.step()
    assert card(engine, combo)["status"] == "market closed"


def test_other_legs_stay_protected_after_one_leg_expired(open_site):
    clock = Clock(2026, 12, 8, 15, 35)
    engine, broker, _ = open_site(clock, [position(-65), expiring_position()])
    combo = engine.combine([KEY, EXPIRING_KEY])
    arm(engine, combo, stoploss=-3000, buffer=0)
    push(broker, clock, CE[2], 191.0)
    engine.step()
    shown = card(engine, combo)
    assert shown["status"] == "watching"
    assert EXPIRING_NAME in shown["alert"] and "stopped trading" in shown["alert"]
    push(broker, clock, CE[2], 260.0)        # the expired leg has no order book any more
    engine.step()
    assert card(engine, combo)["status"] == "triggered"
    line = engine.repo.activity()[0]["text"]
    assert "buy 65 29 Dec 2026 NIFTY 25000 CE" in line
    assert f"buy 65 {EXPIRING_NAME}" not in line
    assert f"No order for {EXPIRING_NAME}" in line


def test_combos_saved_earlier_get_their_expiry_date(open_site):
    clock = Clock(2026, 12, 4, 11, 0)
    engine, _, _ = open_site(clock)
    combo = engine.combine([KEY])
    del engine.combos[combo]["legs"][0]["expiry"]
    engine.repo.save_combo(combo, engine.combos[combo])
    again, _, _ = open_site(clock)
    assert again.combos[combo]["legs"][0]["expiry"] == "2026-12-29"


@pytest.mark.parametrize("when, asks", [
    ((2026, 12, 4, 15, 38), True), ((2026, 12, 4, 15, 41), False),
    ((2026, 12, 7, 15, 44), True), ((2026, 12, 7, 15, 46), False),
])
def test_backup_prices_are_asked_for_until_the_close(open_site, when, asks):
    clock = Clock(*when)
    _, broker, fake = open_site(clock)
    clock.now += 4                       # no price updates, only the "alive" signal
    broker.telemetry.feed_message(1)
    fake.calls.clear()
    broker.run_once()
    assert (("GET", "/quote") in fake.calls) is asks
