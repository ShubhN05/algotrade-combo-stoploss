import hashlib
import struct

import pytest

from algotrade.broker.kite_client import KiteClient, OrdersBlocked, SessionExpired
from algotrade.broker.kite_feed import parse_frame
from algotrade.broker.zerodha import ZerodhaBroker
from algotrade.services.engine import Engine
from algotrade.storage.database import Repository
from fake_kite import CE, INDEX_TOKEN, FakeKite, SilentFeed, frame, full_packet, position, trade

KEY = "NFO:NIFTY26DEC25000CE:NRML"


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


def client(fake, clock=None):
    return KiteClient("apikey", "token", transport=fake, sleep=lambda s: None,
                      clock=clock or Clock())


@pytest.fixture
def setup(tmp_path):
    fake, clock = FakeKite(), Clock()
    broker = ZerodhaBroker(client(fake, clock), clock=clock, feed_factory=SilentFeed, threads=False)
    broker.start()
    engine = Engine(broker, Repository(tmp_path / "z.db"), clock=clock)
    yield engine, broker, fake, clock
    engine.repo.close()


def card(engine, combo_id):
    return next(c for c in engine.state()["combos"] if c["id"] == combo_id)


def arm(engine, combo_id, **changes):
    engine.update_rule(combo_id, changes, version=card(engine, combo_id)["version"])


def push(broker, clock, price, ts):
    clock.now += 0.3
    broker.on_binary(frame(full_packet(CE[2], price, price - 0.1, price + 0.1, ts)))


def test_no_order_can_be_sent():
    fake = FakeKite()
    kite = client(fake)
    for method, path in (("POST", "/orders/regular"), ("PUT", "/orders/regular/1"),
                         ("DELETE", "/orders/regular/1"), ("GET", "/orders/regular"),
                         ("POST", "/portfolio/positions"), ("PUT", "/portfolio/positions"),
                         ("POST", "/gtt/triggers"), ("GET", "/quote/../orders")):
        with pytest.raises(OrdersBlocked):
            kite.request(method, path)
    assert fake.calls == []


def test_session_exchange_checksum():
    sent = {}

    def transport(method, url, headers, body):
        sent.update(body=body.decode(), headers=headers)
        return 200, b'{"status":"success","data":{"user_id":"AB1234","access_token":"t"}}'

    KiteClient("apikey", transport=transport).exchange("reqtok", "secret")
    expected = hashlib.sha256(b"apikeyreqtoksecret").hexdigest()
    assert expected in sent["body"] and "secret=" not in sent["body"]
    assert sent["headers"]["X-Kite-Version"] == "3"


def test_expired_session():
    fake = FakeKite()
    fake.expired = True
    with pytest.raises(SessionExpired):
        client(fake).get("/portfolio/positions")


def test_parse_full_and_index_packets():
    index = struct.pack(">8i", INDEX_TOKEN, 2500050, 2510000, 2490000, 2495000, 2498000, 2050, 77)
    ticks = parse_frame(frame(full_packet(111, 190.5, 190.4, 190.6, 55), index))
    assert (ticks[0]["last"], ticks[0]["bid"], ticks[0]["ask"], ticks[0]["ts"]) == (190.5, 190.4, 190.6, 55)
    assert ticks[1]["kind"] == "index" and ticks[1]["last"] == 25000.5 and ticks[1]["close"] == 24980.0
    assert parse_frame(b"\x00") == [] and parse_frame(frame(b"abc")) == []


def test_reads_positions_holdings_and_indices(setup):
    engine, broker, *_ = setup
    state = engine.state()
    assert [p["key"] for p in state["positions"]] == [KEY]
    assert state["positions"][0]["underlying"] == "NIFTY" and state["positions"][0]["kind"] == "CE"
    assert state["holdings"][0]["symbol"] == "INFY"
    assert state["indices"][0]["name"] == "NIFTY 50"
    assert broker.health()[0]


def test_fired_rule_only_records_would_exit(setup):
    engine, broker, fake, clock = setup
    combo = engine.combine([KEY])
    arm(engine, combo, stoploss=-3000, buffer=0.3)
    base = broker.quotes()[KEY].ts
    for i, price in enumerate((250.0, 251.0)):
        push(broker, clock, price, base + 1 + i)
        engine.step()
    assert card(engine, combo)["status"] == "triggered"
    assert card(engine, combo)["legs"][0]["quantity"] == -65
    assert all(method == "GET" for method, _ in fake.calls)
    assert "Nothing was sent" in engine.state()["activity"][0]["text"]


def test_older_price_ignored_same_second_accepted(setup):
    _, broker, _, clock = setup
    base = broker.quotes()[KEY].ts + 5
    push(broker, clock, 200.0, base)
    push(broker, clock, 201.0, base)
    assert broker.quotes()[KEY].last == 201.0
    push(broker, clock, 150.0, base - 1)
    assert broker.quotes()[KEY].last == 201.0


def test_stale_prices_stop_the_rules(setup):
    engine, broker, fake, clock = setup
    combo = engine.combine([KEY])
    arm(engine, combo, stoploss=-3000, buffer=0)
    push(broker, clock, 250.0, broker.quotes()[KEY].ts + 1)
    clock.now += 60                       # nothing fresh since
    assert not broker.health()[0]
    engine.step()
    assert card(engine, combo)["status"] == "watching"


def test_expired_login_is_not_protected(setup):
    engine, broker, fake, clock = setup
    fake.expired = True
    clock.now += 5
    broker.run_once()
    ok, text = broker.health()
    assert not ok and "log in" in text.lower()


def test_trade_on_zerodha_books_pnl(setup):
    engine, broker, fake, clock = setup
    combo = engine.combine([KEY])
    fake.trades = [trade("t1", "BUY", 65, 172.0)]
    fake.positions = []
    clock.now += 4
    broker.run_once()
    engine.step()
    assert card(engine, combo)["status"] == "closed"
    assert card(engine, combo)["booked"] == pytest.approx((182 - 172) * 65)


def test_change_without_a_trade_asks_to_confirm(setup):
    engine, broker, fake, clock = setup
    combo = engine.combine([KEY])
    fake.positions = [position(-130)]
    for _ in range(4):
        clock.now += 4
        broker.run_once()
        engine.step()
    assert card(engine, combo)["status"] == "confirm entry"
    assert card(engine, combo)["legs"][0]["quantity"] == -130


def test_when_zerodha_stops_the_old_price_keeps_its_old_time(setup):
    engine, broker, fake, clock = setup
    push(broker, clock, 200.0, broker.quotes()[KEY].ts + 1)
    seen_at = clock.now
    fake.expired = True
    clock.now += 40
    broker.run_once()
    state = engine.state()
    assert not state["health"]["ok"]
    assert state["health"]["at"] == seen_at and state["now"] == clock.now
    assert state["positions"][0]["price"] == 200.0       # kept, and marked old by the screen


def test_a_failing_holdings_request_does_not_stop_prices(setup):
    engine, broker, fake, clock = setup
    original = broker.client.transport

    def transport(method, url, headers, body):
        if "/portfolio/holdings" in url:
            return 500, b'{"status":"error","message":"x","error_type":"GeneralException"}'
        return original(method, url, headers, body)

    broker.client.transport = transport
    for _ in range(40):
        clock.now += 2
        broker.run_once()
    assert broker.health()[0]
