import json

from algotrade import config
from algotrade.broker.kite_client import KiteClient, KiteError
from algotrade.broker.telemetry import Telemetry
from algotrade.broker.zerodha import ZerodhaBroker
from fake_kite import INDEX_TOKEN, FakeKite, SilentFeed, frame, full_packet


class Clock:
    now = 1_000_000.0

    def __call__(self):
        return self.now


def started(fake=None, clock=None):
    fake, clock = fake or FakeKite(), clock or Clock()
    client = KiteClient("apikey", "secrettoken", transport=fake, sleep=lambda s: None, clock=clock)
    broker = ZerodhaBroker(client, clock=clock, feed_factory=SilentFeed, threads=False)
    broker.start()
    return broker, fake, clock


def test_only_the_wanted_indices_are_followed():
    broker, *_ = started()
    assert "NSE:NIFTY 50" in config.INDICES and "NSE:NIFTY METAL" not in config.INDICES
    assert [i["name"] for i in broker.indices()] == ["NIFTY 50", "SENSEX"]
    assert INDEX_TOKEN in broker.feed.tokens and 999 not in broker.feed.tokens


def test_requests_are_counted_with_time_taken_and_no_secrets():
    broker, fake, clock = started()
    stats = broker.stats()
    groups = {g["name"]: g for g in stats["requests"]}
    assert groups["Positions"]["today"] == 1 and groups["Trades"]["today"] == 1
    assert groups["Price quote (backup)"]["limit_per_second"] == 1
    assert groups["Orders"]["today"] == 0
    assert all(entry["ms"] >= 0 and entry["ok"] for entry in stats["log"])
    text = json.dumps(stats)
    assert "secrettoken" not in text and "apikey" not in text and "?" not in text


def test_old_counts_drop_out_of_the_last_minute():
    clock = Clock()
    stats = Telemetry(clock=clock)
    stats.request("/portfolio/positions", 200, 80.0)
    clock.now += 61
    stats.request("/portfolio/positions", 429, 120.0)
    row = {g["name"]: g for g in stats.snapshot()["requests"]}["Positions"]
    assert (row["last_minute"], row["today"], row["errors"]) == (1, 2, 1)
    assert row["average_ms"] == 100 and row["last_ms"] == 120


def test_websocket_activity_is_reported():
    broker, _, clock = started()
    broker.telemetry.feed_connected()
    broker.telemetry.feed_message(200)
    broker.on_binary(frame(full_packet(111, 190.5, 190.4, 190.6, int(clock.now) - 1)))
    broker.telemetry.feed_ping(23.4)
    feed = broker.stats()["feed"]
    assert feed["connected"] and feed["messages_last_minute"] == 1 and feed["ticks_last_minute"] == 1
    assert feed["ping_ms"] == 23 and feed["seconds_since_message"] == 0
    assert 0 <= feed["price_delay_seconds"] <= 2
    broker.telemetry.feed_disconnected("TimeoutError")
    feed = broker.stats()["feed"]
    assert not feed["connected"] and feed["disconnects"] == 1 and feed["last_problem"] == "TimeoutError"


def test_failed_request_is_counted():
    broker, fake, clock = started()

    def down(*args):
        raise KiteError("Zerodha not reachable (test)")

    broker.client.transport = down
    clock.now += 10
    broker.run_once()
    assert any(not entry["ok"] for entry in broker.stats()["log"])


def test_after_hours_a_living_connection_needs_no_backup_requests():
    broker, fake, clock = started()           # this clock is a weekday evening in India
    for _ in range(30):
        clock.now += 2
        broker.telemetry.feed_message(1)      # Zerodha's small "alive" signal
        broker.run_once()
    quotes = [c for c in fake.calls if c[1] == "/quote"]
    assert len(quotes) == 1 and broker.health()[0]
    clock.now += 20                           # the signal stops too
    broker.run_once()
    assert len([c for c in fake.calls if c[1] == "/quote"]) == 2
